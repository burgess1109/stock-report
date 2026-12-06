"""臺灣證券交易所資料：上市公司清單與個股日成交（STOCK_DAY）。"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import httpx
import pandas as pd

from stock_report.data.cache import FileCache, Policy, month_policy, permanent, update_at
from stock_report.data.http import RequestFailedError, send
from stock_report.data.models import DatasetResult, DatasetStatus, SourceMeta, success_text
from stock_report.data.throttle import Throttle
from stock_report.dates import shift_month

LISTING_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap03_L"
STOCK_DAY_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY"
LISTING_SOURCE = "臺灣證券交易所 OpenAPI 上市公司基本資料（t187ap03_L）"
STOCK_DAY_SOURCE = "臺灣證券交易所 STOCK_DAY"

STOCK_DAY_FIELDS = ["日期", "成交股數", "成交金額", "開盤價", "最高價", "最低價", "收盤價", "漲跌價差", "成交筆數"]
_MISSING = {"", "--", "---", "----"}
NO_DATA = "沒有符合條件的資料"
FINANCIAL_INDUSTRY = "17"  # 金融保險業
SHARES_FIELD = "已發行普通股數或TDR原股發行股數"

# 證交所產業別代碼
INDUSTRIES = {
    "01": "水泥工業", "02": "食品工業", "03": "塑膠工業", "04": "紡織纖維", "05": "電機機械",
    "06": "電器電纜", "08": "玻璃陶瓷", "09": "造紙工業", "10": "鋼鐵工業", "11": "橡膠工業",
    "12": "汽車工業", "14": "建材營造業", "15": "航運業", "16": "觀光餐旅", "17": "金融保險業",
    "18": "貿易百貨業", "19": "綜合", "20": "其他業", "21": "化學工業", "22": "生技醫療業",
    "23": "油電燃氣業", "24": "半導體業", "25": "電腦及週邊設備業", "26": "光電業", "27": "通信網路業",
    "28": "電子零組件業", "29": "電子通路業", "30": "資訊服務業", "31": "其他電子業", "32": "文化創意業",
    "33": "農業科技業", "35": "綠能環保", "36": "數位雲端", "37": "運動休閒", "38": "居家生活",
}


class UnsupportedCodeError(ValueError):
    """代號不在上市公司清單中。"""


class StockDayUnavailableError(RuntimeError):
    """日成交無法取得；報告無法產生。"""


class TwseFormatError(RuntimeError):
    """證交所回應格式與預期不符。"""


class TwseStatError(RuntimeError):
    """證交所回應「OK」與「沒有符合條件的資料」以外的狀態（例如系統忙碌）。"""


class TwseBlockedError(RuntimeError):
    """證交所回應不是 JSON（可能被暫時封鎖），停止後續請求。"""


# ---- 正規化 ----


def roc_to_date(text: str) -> date:
    """民國日期 `115/12/04` 轉西元：西元年 = 民國年 + 1911。"""
    try:
        y, m, d = (int(p) for p in text.strip().split("/"))
        return date(y + 1911, m, d)
    except (ValueError, AttributeError) as exc:
        raise ValueError(f"無法解析的民國日期：{text!r}") from exc


def roc_compact_to_date(text: str) -> date:
    """民國日期 `1151203` 轉西元。"""
    s = text.strip()
    try:
        return date(int(s[:-4]) + 1911, int(s[-4:-2]), int(s[-2:]))
    except ValueError as exc:
        raise ValueError(f"無法解析的民國日期：{text!r}") from exc


def parse_number(text: str | None) -> float | None:
    """移除千分位；`--`、`---`、空字串為缺值。"""
    if text is None:
        return None
    s = str(text).strip().replace(",", "")
    if s in _MISSING:
        return None
    return float(s)


def parse_change(text: str) -> tuple[float | None, bool]:
    """漲跌價差：`+`/`-`/`X` 表示漲／跌／不比價。回傳 (漲跌, 是否不比價)。"""
    s = str(text).strip()
    if s.startswith("X"):
        return None, True
    return parse_number(s), False


def normalize_stock_day(payload: dict[str, Any]) -> pd.DataFrame:
    fields = payload.get("fields") or []
    if fields[: len(STOCK_DAY_FIELDS)] != STOCK_DAY_FIELDS:
        raise TwseFormatError(f"STOCK_DAY 欄位與預期不符，實際欄位：{fields}")
    note_idx = fields.index("註記") if "註記" in fields else None
    rows = []
    width = max(len(STOCK_DAY_FIELDS), (note_idx or 0) + 1)
    for raw in payload.get("data") or []:
        if not isinstance(raw, list) or len(raw) < width:
            raise TwseFormatError(f"資料列欄位數不足：{raw!r}")
        change, not_comparable = parse_change(raw[7])
        note = str(raw[note_idx]).strip() if note_idx is not None else ""
        volume = parse_number(raw[1])
        turnover = parse_number(raw[2])
        rows.append(
            {
                "date": roc_to_date(raw[0]),
                "volume": None if volume is None else int(volume),
                "turnover": None if turnover is None else int(turnover),
                "open": parse_number(raw[3]),
                "high": parse_number(raw[4]),
                "low": parse_number(raw[5]),
                "close": parse_number(raw[6]),
                "change": change,
                "not_comparable": not_comparable,
                "note": note,
                "has_note": bool(note),
            }
        )
    frame = pd.DataFrame(rows, columns=[
        "date", "volume", "turnover", "open", "high", "low", "close", "change", "not_comparable", "note", "has_note",
    ])
    for col in ("volume", "turnover"):
        frame[col] = frame[col].astype("Int64")
    for col in ("open", "high", "low", "close", "change"):
        frame[col] = frame[col].astype("Float64")
    return frame


# ---- 客戶端 ----


@dataclass
class Fetched:
    payload: Any
    fetched_at: datetime | None
    cached: bool
    stale_reason: str | None = None


@dataclass
class ListedCompany:
    code: str
    name: str
    industry: str
    listed_date: date | None
    as_of: date | None
    industry_code: str = ""
    # 已發行普通股數；作為外資持股比例推估值與借券賣出占比的分母
    shares_issued: int | None = None

    @property
    def is_financial(self) -> bool:
        return self.industry_code == FINANCIAL_INDUSTRY


def _months_back(today: date, n: int) -> list[tuple[int, int]]:
    """從 today 所在月份往前 n 個月，回傳由舊到新的 (年, 月)。"""
    return [shift_month(today.year, today.month, -i) for i in range(n, -1, -1)]


class TwseClient:
    def __init__(
        self,
        http: httpx.Client,
        cache: FileCache,
        throttle: Throttle,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.http = http
        self.cache = cache
        self.throttle = throttle
        self.sleep = sleep
        self.blocked = False
        self.listing_status = ""

    def _get_json(self, dataset: str, key: str, url: str, params: dict | None, policy: Policy) -> Fetched:
        """新取得的回應尚未寫入快取，fetched_at 為 None。

        請求重試後仍失敗時，退回同一個 key 的過期快取，並記下失敗原因。
        """
        hit = self.cache.get("twse", dataset, key, policy)
        if hit is not None:
            return Fetched(hit.payload, hit.fetched_at, True)
        try:
            if self.blocked:
                raise TwseBlockedError("證交所先前拒絕請求，已停止後續證交所請求")
            resp = send(self.http, self.throttle, url, params, sleep=self.sleep)
            if resp.status_code in (403, 429):
                self.blocked = True
                raise TwseBlockedError(f"證交所回應 HTTP {resp.status_code}，可能已被暫時封鎖；停止後續證交所請求")
            if resp.status_code != 200:
                raise RequestFailedError(f"HTTP {resp.status_code}")
            try:
                payload = resp.json()
            except ValueError as exc:
                self.blocked = True
                raise TwseBlockedError("證交所回應不是 JSON，可能已被暫時封鎖；停止後續證交所請求") from exc
        except (RequestFailedError, TwseBlockedError) as exc:
            stale = self._stale(dataset, key, str(exc))
            if stale is not None:
                return stale
            raise
        return Fetched(payload, None, False)

    def _stale(self, dataset: str, key: str, reason: str) -> Fetched | None:
        old = self.cache.get("twse", dataset, key, permanent())
        if old is None:
            return None
        return Fetched(old.payload, old.fetched_at, True, stale_reason=reason)

    def _store(self, dataset: str, key: str, params: dict | None, payload: Any) -> datetime:
        return self.cache.put("twse", dataset, key, params or {}, payload).fetched_at

    # 上市公司清單

    def listing(self) -> dict[str, ListedCompany]:
        policy = update_at(0, weekdays_only=False)
        got = self._get_json("listing", "t187ap03_L", LISTING_URL, None, policy)
        payload = got.payload
        try:
            out = _parse_listing(payload)
        except (ValueError, TypeError, AttributeError) as exc:
            raise TwseFormatError(f"上市公司清單格式不符：{exc}") from exc
        fetched_at = got.fetched_at
        if not got.cached:
            fetched_at = self._store("listing", "t187ap03_L", None, payload)
        self.listing_status = success_text(got.cached, fetched_at, got.stale_reason)
        return out

    def company(self, code: str) -> ListedCompany:
        companies = self.listing()
        if code not in companies:
            raise UnsupportedCodeError(f"代號 {code} 不在證交所上市公司清單中（本工具只支援上市股票）")
        return companies[code]

    # 個股日成交

    def stock_day(self, code: str, today: date, listed_date: date | None = None, months: int = 13) -> DatasetResult:
        """取得 today 所在月份往前 months 個月的日成交（上市日前的月份略過）。"""
        frames = []
        fetched_times: list[datetime] = []
        stale_hits: list[Fetched] = []
        notes: list[str] = []
        all_cached = True
        current = (today.year, today.month)
        try:
            for y, m in _months_back(today, months):
                if listed_date and (y, m) < (listed_date.year, listed_date.month):
                    continue
                key = f"{code}_{y}{m:02d}"
                params = {"date": f"{y}{m:02d}01", "stockNo": code, "response": "json"}
                got = self._get_json("STOCK_DAY", key, STOCK_DAY_URL, params, month_policy(y, m))
                try:
                    frame = _parse_month(got.payload, y, m)
                except (TwseStatError, TwseFormatError, ValueError, TypeError) as exc:
                    # 剛取得的回應不能用（例如系統忙碌、格式異常）：退回該月過期快取
                    stale = None if got.cached else self._stale("STOCK_DAY", key, str(exc))
                    if stale is None:
                        raise
                    got = stale
                    frame = _parse_month(got.payload, y, m)
                fetched_at = got.fetched_at
                if not got.cached:
                    fetched_at = self._store("STOCK_DAY", key, params, got.payload)
                if got.stale_reason:
                    stale_hits.append(got)
                all_cached &= got.cached
                fetched_times.append(fetched_at)
                if frame is None:
                    if (y, m) != current:
                        notes.append(f"{y}-{m:02d} 查無成交資料")
                    continue
                frames.append(frame)
        except (RequestFailedError, TwseBlockedError) as exc:
            raise StockDayUnavailableError(f"證交所日成交無法取得：{exc}") from exc
        except TwseStatError as exc:
            raise StockDayUnavailableError(f"證交所日成交無法取得：{exc}") from exc
        except (ValueError, TypeError, TwseFormatError) as exc:
            raise StockDayUnavailableError(f"證交所日成交資料格式異常：{exc}") from exc
        if not frames or not any(f["close"].notna().any() for f in frames):
            raise StockDayUnavailableError("日成交無法取得：期間內查無有成交的交易日")
        frame = pd.concat(frames, ignore_index=True).sort_values("date").reset_index(drop=True)
        meta = SourceMeta(
            source=STOCK_DAY_SOURCE,
            start_date=frame["date"].iloc[0],
            end_date=frame["date"].iloc[-1],
            latest_date=frame["date"].iloc[-1],
            fetched_at=min(f.fetched_at for f in stale_hits) if stale_hits else max(fetched_times),
            from_cache=all_cached,
            stale_reason=stale_hits[0].stale_reason if stale_hits else None,
            notes=notes,
        )
        return DatasetResult("個股日成交", DatasetStatus.OK, meta, frame)


def _parse_month(payload: Any, y: int, m: int) -> pd.DataFrame | None:
    """解析一個月份的回應；「沒有符合條件的資料」回傳 None（該月沒有成交）。"""
    if not isinstance(payload, dict):
        raise TwseFormatError(f"{y}-{m:02d} 回應形狀不符：{type(payload).__name__}")
    stat = str(payload.get("stat"))
    if stat == "OK":
        return normalize_stock_day(payload)
    if NO_DATA in stat:
        return None
    raise TwseStatError(f"{y}-{m:02d} 日成交回應：{stat}")


def _parse_listing(payload: Any) -> dict[str, ListedCompany]:
    if not isinstance(payload, list):
        raise TypeError(f"預期為清單，實際為 {type(payload).__name__}")
    out = {}
    for row in payload:
        code = str(row.get("公司代號", "")).strip()
        if not code:
            continue
        ind = str(row.get("產業別", "")).strip()
        listed = str(row.get("上市日期", "")).strip()
        as_of = str(row.get("出表日期", "")).strip()
        out[code] = ListedCompany(
            code=code,
            name=str(row.get("公司簡稱", "")).strip(),
            industry=INDUSTRIES.get(ind, f"產業別代碼 {ind}"),
            listed_date=datetime.strptime(listed, "%Y%m%d").date() if listed else None,
            as_of=roc_compact_to_date(as_of) if as_of else None,
            industry_code=ind,
            shares_issued=_parse_shares(row.get(SHARES_FIELD)),
        )
    return out


def _parse_shares(text: Any) -> int | None:
    """已發行普通股數：移除逗號與空白後轉整數；空白或無法解析時為 None（只讓推估值缺值，不拋錯）。"""
    s = str(text or "").replace(",", "").strip()
    if not s.isdigit():
        return None
    n = int(s)
    return n or None
