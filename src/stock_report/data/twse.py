"""臺灣證券交易所資料：上市公司清單、個股日成交（STOCK_DAY）、市場對照與全市場篩選資料。"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, NamedTuple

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
TAIEX_URL = "https://www.twse.com.tw/rwd/zh/TAIEX/MI_5MINS_HIST"
MI_INDEX_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX"
STOCK_DAY_ALL_URL = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
TAIEX_SOURCE = "臺灣證券交易所 MI_5MINS_HIST（發行量加權股價指數歷史資料）"
MI_INDEX_SOURCE = "臺灣證券交易所 MI_INDEX（每日收盤行情－價格指數）"
STOCK_DAY_ALL_SOURCE = "臺灣證券交易所 OpenAPI STOCK_DAY_ALL（上市個股日成交資訊）"
TAIEX_FIELDS = ["日期", "開盤指數", "最高指數", "最低指數", "收盤指數"]
PRICE_INDEX_TABLE = "價格指數(臺灣證券交易所)"
STOCK_DAY_SOURCE = "臺灣證券交易所 STOCK_DAY"
BWIBBU_ALL_URL = "https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL"
INCOME_ALL_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap06_L_ci"
BWIBBU_ALL_SOURCE = "臺灣證券交易所 OpenAPI BWIBBU_ALL（上市個股本益比、殖利率及股價淨值比）"
INCOME_ALL_SOURCE = "臺灣證券交易所 OpenAPI t187ap06_L_ci（上市公司綜合損益表－一般業）"
DAILY_ALL_SOURCE = "臺灣證券交易所 MI_INDEX（每日收盤行情－全部）"
DAILY_ALL_TABLE = "每日收盤行情"
OPERATING_INCOME_FIELD = "營業利益（損失）"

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


class DailyTurnoverError(RuntimeError):
    """某個交易日的每日收盤行情無法取得；篩選需要完整的 20 個交易日。"""

    def __init__(self, day: date, reason: str, no_data: bool = False) -> None:
        super().__init__(f"每日收盤行情無法取得：{day.isoformat()}，{reason}")
        self.day = day
        self.reason = reason
        self.no_data = no_data  # 回應「沒有符合條件的資料」（例如當日尚未發布），不是連線或格式錯誤


# 解析回應時可能出現的錯誤；剛取得的回應遇到這些錯誤時改用過期快取
_PARSE_ERRORS = (TwseStatError, TwseFormatError, ValueError, TypeError, KeyError, IndexError)
# 市場對照資料不影響必要資料：這些錯誤只讓對應區塊標示無法取得，不中止報告
_RECOVERABLE = (RequestFailedError, TwseBlockedError, *_PARSE_ERRORS)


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


def parse_optional_number(text: str | None) -> float | None:
    """篩選另外讀取、不屬於必要欄位的數值（收盤價、殖利率）：無法解析或不是有限數字時為缺值，只影響那一列。"""
    try:
        v = parse_number(text)
    except ValueError:
        return None
    return v if v is not None and math.isfinite(v) else None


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
        self.companies: dict[str, ListedCompany] = {}  # 最近一次解析的上市公司清單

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

    def _fetch_parsed(
        self,
        dataset: str,
        key: str,
        url: str,
        params: dict | None,
        policy: Policy,
        parse: Callable[[Any], Any],
        cache_empty: bool = True,
    ) -> tuple[Any, Fetched]:
        """取得並解析一份回應。剛取得的回應不能用（系統忙碌、格式異常）時退回過期快取。

        parse 回傳 None 表示回應中沒有所需資料；cache_empty 為 False 時這種回應不寫入快取。
        回傳的 Fetched 的 fetched_at 為快取時間；未寫入快取時為 None。
        """
        got = self._get_json(dataset, key, url, params, policy)
        try:
            parsed = parse(got.payload)
        except _PARSE_ERRORS as exc:
            stale = None if got.cached else self._stale(dataset, key, str(exc))
            if stale is None:
                raise
            got = stale
            parsed = parse(got.payload)
        if not got.cached and (parsed is not None or cache_empty):
            got = Fetched(got.payload, self._store(dataset, key, params, got.payload), False, got.stale_reason)
        return parsed, got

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
        self.companies = out
        return out

    def company(self, code: str) -> ListedCompany:
        companies = self.listing()
        if code not in companies:
            raise UnsupportedCodeError(f"代號 {code} 不在證交所上市公司清單中（本工具只支援上市股票）")
        return companies[code]

    # 加權指數、類股指數、全市場收盤行情

    def taiex_months(self, base_date: date, months: int = 7) -> DatasetResult:
        """報告基準日所在月份與往前 months 個月份的加權指數；無法取得時回傳無法取得的結果，不拋錯。

        往前 7 個月份：報告基準日在月初、期間又含春節時，仍能涵蓋往前第 120 個交易日。
        """
        frames, fetched, stale_hits, notes, all_cached = [], [], [], [], True
        # 由新到舊抓：交易日以加權指數逐日往前數，中間缺一個月會讓日期錯位，
        # 所以遇到第一個失敗的月份就停下，捨棄它與更早的月份，保留連續的日期
        for y, m in reversed(_months_back(base_date, months)):
            params = {"date": f"{y}{m:02d}01", "response": "json"}
            try:
                frame, got = self._fetch_parsed(
                    "MI_5MINS_HIST", f"{y}{m:02d}", TAIEX_URL, params, month_policy(y, m),
                    lambda p, y=y, m=m: _parse_taiex(p, y, m), cache_empty=False,
                )
            except _RECOVERABLE as exc:
                if not frames:
                    return DatasetResult.unavailable("加權指數", DatasetStatus.UNAVAILABLE_ERROR, TAIEX_SOURCE, str(exc))
                notes.append(f"{y}-{m:02d} 及更早月份的加權指數無法取得：{exc}")
                all_cached = False
                break
            all_cached &= got.cached
            if got.fetched_at:
                fetched.append(got.fetched_at)
            if got.stale_reason:
                stale_hits.append(got)
            if frame is not None:
                frames.append(frame)
        frame = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["date", "open", "high", "low", "close"])
        frame = frame[frame["close"].notna()].sort_values("date").reset_index(drop=True)
        if frame.empty:
            return DatasetResult.unavailable("加權指數", DatasetStatus.UNAVAILABLE_ERROR, TAIEX_SOURCE, "查無資料")
        meta = SourceMeta(
            source=TAIEX_SOURCE,
            start_date=frame["date"].iloc[0],
            end_date=frame["date"].iloc[-1],
            latest_date=frame["date"].iloc[-1],
            fetched_at=min(g.fetched_at for g in stale_hits) if stale_hits else (max(fetched) if fetched else None),
            from_cache=all_cached,
            stale_reason=stale_hits[0].stale_reason if stale_hits else None,
            notes=notes,
        )
        return DatasetResult("加權指數", DatasetStatus.OK, meta, frame)

    def sector_closes(self, index_name: str, dates: list[date]) -> SectorCloses:
        """只對指定日期請求類股指數；成功且含價格指數表的回應永久快取。取不到的日期記錄原因，不拋錯。"""
        closes: dict[date, float | None] = {}
        reasons: dict[date, str] = {}
        fetched, stale_hits, all_cached = [], [], True
        for d in dates:
            params = {"date": d.strftime("%Y%m%d"), "type": "IND", "response": "json"}
            try:
                table, got = self._fetch_parsed(
                    "MI_INDEX", d.strftime("%Y%m%d"), MI_INDEX_URL, params, permanent(), _parse_sector, cache_empty=False
                )
            except _RECOVERABLE as exc:
                closes[d], reasons[d] = None, str(exc)
                all_cached = False
                continue
            all_cached &= got.cached
            if got.fetched_at:
                fetched.append(got.fetched_at)
            if got.stale_reason:
                stale_hits.append(got)
            if table is None:
                closes[d], reasons[d] = None, "當日查無價格指數資料"
            elif table.get(index_name) is None:
                closes[d], reasons[d] = None, f"回應中找不到{index_name}"
            else:
                closes[d] = table[index_name]
        ok = [d for d, v in closes.items() if v is not None]
        meta = SourceMeta(
            source=MI_INDEX_SOURCE,
            start_date=min(ok) if ok else None,
            end_date=max(ok) if ok else None,
            latest_date=max(ok) if ok else None,
            fetched_at=min(g.fetched_at for g in stale_hits) if stale_hits else (max(fetched) if fetched else None),
            from_cache=all_cached,
            stale_reason=stale_hits[0].stale_reason if stale_hits else None,
        )
        return SectorCloses(index_name, closes, reasons, meta)

    def stock_day_all(self) -> DatasetResult:
        """最新一個交易日的全部上市證券收盤；無法取得時回傳無法取得的結果，不拋錯。"""
        try:
            frame, got = self._fetch_parsed(
                "STOCK_DAY_ALL", "latest", STOCK_DAY_ALL_URL, None, update_at(14, 30), _parse_stock_day_all
            )
        except _RECOVERABLE as exc:
            return DatasetResult.unavailable("全市場收盤行情", DatasetStatus.UNAVAILABLE_ERROR, STOCK_DAY_ALL_SOURCE, str(exc))
        if frame.empty:
            return DatasetResult.unavailable("全市場收盤行情", DatasetStatus.UNAVAILABLE_ERROR, STOCK_DAY_ALL_SOURCE, "查無資料")
        day = frame["date"].max()
        meta = SourceMeta(
            source=STOCK_DAY_ALL_SOURCE, start_date=day, end_date=day, latest_date=day,
            fetched_at=got.fetched_at, from_cache=got.cached, stale_reason=got.stale_reason,
        )
        return DatasetResult("全市場收盤行情", DatasetStatus.OK, meta, frame)

    # 全市場篩選：本益比、一般業損益表、每日收盤行情

    def valuation_all(self) -> DatasetResult:
        """最新一個交易日全部上市股票的本益比與股價淨值比；無法取得時回傳無法取得的結果，不拋錯。"""
        try:
            frame, got = self._fetch_parsed(
                "BWIBBU_ALL", "latest", BWIBBU_ALL_URL, None, update_at(14, 30), _parse_bwibbu_all
            )
        except _RECOVERABLE as exc:
            return DatasetResult.unavailable("本益比、股價淨值比", DatasetStatus.UNAVAILABLE_ERROR, BWIBBU_ALL_SOURCE, str(exc))
        day = frame["date"].max()
        meta = SourceMeta(
            source=BWIBBU_ALL_SOURCE, start_date=day, end_date=day, latest_date=day,
            fetched_at=got.fetched_at, from_cache=got.cached, stale_reason=got.stale_reason,
        )
        return DatasetResult("本益比、股價淨值比", DatasetStatus.OK, meta, frame)

    def income_all(self) -> DatasetResult:
        """最新一期一般業綜合損益表的累計營業利益（該期所屬年度 1 月 1 日起到該季季末）；無法取得時回傳無法取得的結果，不拋錯。"""
        try:
            frame, got = self._fetch_parsed(
                "t187ap06_L_ci", "latest", INCOME_ALL_URL, None, update_at(0, weekdays_only=False), _parse_income_all
            )
        except _RECOVERABLE as exc:
            return DatasetResult.unavailable("一般業綜合損益表", DatasetStatus.UNAVAILABLE_ERROR, INCOME_ALL_SOURCE, str(exc))
        ends = [_quarter_end(y, q) for y, q in frame[["year", "quarter"]].drop_duplicates().itertuples(index=False)]
        meta = SourceMeta(
            source=INCOME_ALL_SOURCE, start_date=min(ends), end_date=max(ends), latest_date=max(ends),
            fetched_at=got.fetched_at, from_cache=got.cached, stale_reason=got.stale_reason,
        )
        return DatasetResult("一般業綜合損益表", DatasetStatus.OK, meta, frame)

    def daily_turnover(self, dates: list[date]) -> DailyTurnover:
        """dates 各日全部上市證券的成交金額與收盤價；由新到舊請求，任一日失敗即停止並拋出 DailyTurnoverError。

        成功取得含「每日收盤行情」表格的回應永久快取；快取鍵與類股指數（type=IND）分開。
        """
        turnover: dict[date, dict[str, int]] = {}
        close: dict[date, dict[str, float | None]] = {}
        close_missing: list[date] = []
        fetched, stale_hits, all_cached = [], [], True
        for d in sorted(dates, reverse=True):
            params = {"date": d.strftime("%Y%m%d"), "type": "ALLBUT0999", "response": "json"}
            try:
                table, got = self._fetch_parsed(
                    "MI_INDEX_ALL", d.strftime("%Y%m%d"), MI_INDEX_URL, params, permanent(), _parse_daily_all, cache_empty=False
                )
            except _RECOVERABLE as exc:
                raise DailyTurnoverError(d, str(exc)) from exc
            if table is None:
                raise DailyTurnoverError(d, "當日查無每日收盤行情", no_data=True)
            quotes, has_close = table
            turnover[d] = {code: q.turnover for code, q in quotes.items()}
            close[d] = {code: q.close for code, q in quotes.items()}
            if not has_close:
                close_missing.append(d)
            all_cached &= got.cached
            if got.fetched_at:
                fetched.append(got.fetched_at)
            if got.stale_reason:
                stale_hits.append((d, got))
        meta = SourceMeta(
            source=DAILY_ALL_SOURCE,
            start_date=min(turnover) if turnover else None,
            end_date=max(turnover) if turnover else None,
            latest_date=max(turnover) if turnover else None,
            fetched_at=min(g.fetched_at for _, g in stale_hits) if stale_hits else (max(fetched) if fetched else None),
            from_cache=all_cached,
            stale_reason=stale_hits[0][1].stale_reason if stale_hits else None,
        )
        return DailyTurnover(turnover, meta, [d for d, _ in stale_hits], close, sorted(close_missing))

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
                frame, got = self._fetch_parsed(
                    "STOCK_DAY", key, STOCK_DAY_URL, params, month_policy(y, m), lambda p: _parse_month(p, y, m)
                )
                fetched_at = got.fetched_at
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


@dataclass
class SectorCloses:
    """類股指數各日期的收盤；取不到的日期記錄原因。"""

    index_name: str
    closes: dict[date, float | None]
    reasons: dict[date, str]
    meta: SourceMeta


class DailyQuote(NamedTuple):
    turnover: int  # 元
    close: float | None  # 元；當日無成交為 None


@dataclass
class DailyTurnover:
    """各交易日全部上市證券的成交金額 {日期: {代號: 元}} 與收盤價 {日期: {代號: 元或 None}}。"""

    turnover: dict[date, dict[str, int]]
    meta: SourceMeta
    stale_dates: list[date] = field(default_factory=list)
    close: dict[date, dict[str, float | None]] = field(default_factory=dict)
    close_missing: list[date] = field(default_factory=list)  # 回應缺少「收盤價」欄位的日期

    def closes(self) -> dict[str, tuple[float, date]]:
        """每個代號由最新交易日往前第一個有收盤價的 (收盤價, 日期)；全部日期都沒有收盤價的代號不列出。"""
        out: dict[str, tuple[float, date]] = {}
        for d in sorted(self.close, reverse=True):
            for code, price in self.close[d].items():
                if price is not None and code not in out:
                    out[code] = (price, d)
        return out


def _quarter_end(year: int, quarter: int) -> date:
    """財報季別的季末日；與 metrics.financial_statements.quarter_end 相同，資料層不依賴計算層。"""
    return date(year, quarter * 3, 30 if quarter in (2, 3) else 31)


def _parse_bwibbu_all(payload: Any) -> pd.DataFrame:
    """全市場本益比、殖利率、股價淨值比；空清單不正常，視為格式錯誤。PEratio 空白為缺值（近四季 EPS 為負或無資料）。

    殖利率不是必要欄位：缺少、空白或無法解析時為缺值，不影響本益比與股價淨值比。
    """
    if not isinstance(payload, list):
        raise TwseFormatError(f"本益比回應形狀不符：{type(payload).__name__}")
    if not payload:
        raise TwseFormatError("本益比回應為空")
    rows = [
        {"date": roc_compact_to_date(str(r["Date"])), "code": str(r["Code"]).strip(),
         "per": parse_number(r.get("PEratio")), "pbr": parse_number(r.get("PBratio")),
         "dividend_yield": parse_optional_number(r.get("DividendYield"))}
        for r in payload
    ]
    frame = pd.DataFrame(rows, columns=["date", "code", "per", "pbr", "dividend_yield"])
    frame[["per", "pbr", "dividend_yield"]] = frame[["per", "pbr", "dividend_yield"]].astype("Float64")
    return frame


def _parse_income_all(payload: Any) -> pd.DataFrame:
    """一般業綜合損益表：年度為民國年；營業利益為最新一期累計數（千元）。"""
    if not isinstance(payload, list):
        raise TwseFormatError(f"綜合損益表回應形狀不符：{type(payload).__name__}")
    if not payload:
        raise TwseFormatError("綜合損益表回應為空")
    rows = []
    for r in payload:
        if OPERATING_INCOME_FIELD not in r:
            raise TwseFormatError(f"綜合損益表缺少欄位「{OPERATING_INCOME_FIELD}」：{sorted(r)}")
        rows.append(
            {"code": str(r["公司代號"]).strip(), "year": int(str(r["年度"]).strip()) + 1911,
             "quarter": int(str(r["季別"]).strip()), "operating_income": parse_number(r.get(OPERATING_INCOME_FIELD))}
        )
    frame = pd.DataFrame(rows, columns=["code", "year", "quarter", "operating_income"])
    frame["operating_income"] = frame["operating_income"].astype("Float64")
    return frame


def _parse_daily_all(payload: Any) -> tuple[dict[str, DailyQuote], bool] | None:
    """單日每日收盤行情：以標題辨識表格，回傳 ({證券代號: (成交金額, 收盤價)}, 是否有收盤價欄位)；
    當日無資料回傳 None，找不到表格或缺少證券代號、成交金額欄位視為格式異常。

    成交金額空白以 0 計。收盤價不是必要欄位：「--」、空白（當日無成交）或無法解析時為 None；
    缺少收盤價欄位時全部為 None，由呼叫端在設定了股價條件時處理。
    """
    if not isinstance(payload, dict):
        raise TwseFormatError(f"每日收盤行情回應形狀不符：{type(payload).__name__}")
    stat = str(payload.get("stat"))
    if stat != "OK":
        if NO_DATA in stat:
            return None
        raise TwseStatError(f"每日收盤行情回應：{stat}")
    for table in payload.get("tables") or []:
        if DAILY_ALL_TABLE not in str(table.get("title") or ""):
            continue
        fields = table.get("fields") or []
        missing = [f for f in ("證券代號", "成交金額") if f not in fields]
        if missing:
            raise TwseFormatError(f"每日收盤行情欄位與預期不符，缺少：{'、'.join(missing)}；實際欄位：{fields}")
        ci, ti = fields.index("證券代號"), fields.index("成交金額")
        pi = fields.index("收盤價") if "收盤價" in fields else None
        out = {}
        for r in table.get("data") or []:
            if not isinstance(r, list) or len(r) <= max(ci, ti):
                raise TwseFormatError(f"每日收盤行情資料列欄位數不足：{r!r}")
            t = parse_number(r[ti])
            close = parse_optional_number(r[pi]) if pi is not None and len(r) > pi else None
            out[str(r[ci]).strip()] = DailyQuote(int(t) if t is not None else 0, close if close and close > 0 else None)
        return out, pi is not None
    raise TwseFormatError("回應中沒有標題含「每日收盤行情」的表格")


def _parse_taiex(payload: Any, y: int, m: int) -> pd.DataFrame | None:
    """加權指數一個月份；「沒有符合條件的資料」回傳 None。"""
    if not isinstance(payload, dict):
        raise TwseFormatError(f"{y}-{m:02d} 加權指數回應形狀不符：{type(payload).__name__}")
    stat = str(payload.get("stat"))
    if NO_DATA in stat:
        return None
    if stat != "OK":
        raise TwseStatError(f"{y}-{m:02d} 加權指數回應：{stat}")
    fields = payload.get("fields") or []
    if fields[: len(TAIEX_FIELDS)] != TAIEX_FIELDS:
        raise TwseFormatError(f"加權指數欄位與預期不符，實際欄位：{fields}")
    rows = []
    for r in payload.get("data") or []:
        if not isinstance(r, list) or len(r) < len(TAIEX_FIELDS):
            raise TwseFormatError(f"加權指數資料列欄位數不足：{r!r}")
        rows.append(
            {"date": roc_to_date(r[0]), "open": parse_number(r[1]), "high": parse_number(r[2]),
             "low": parse_number(r[3]), "close": parse_number(r[4])}
        )
    return pd.DataFrame(rows, columns=["date", "open", "high", "low", "close"])


def _parse_sector(payload: Any) -> dict[str, float | None] | None:
    """單日收盤行情：取「價格指數(臺灣證券交易所)」表，回傳 {指數名稱: 收盤}；當日無資料回傳 None。"""
    if not isinstance(payload, dict):
        raise TwseFormatError(f"類股指數回應形狀不符：{type(payload).__name__}")
    stat = str(payload.get("stat"))
    if stat != "OK":
        if NO_DATA in stat:
            return None
        raise TwseStatError(f"類股指數回應：{stat}")
    for table in payload.get("tables") or []:
        if PRICE_INDEX_TABLE in str(table.get("title") or ""):
            out = {}
            for r in table.get("data") or []:
                if not isinstance(r, list) or len(r) < 2:
                    raise TwseFormatError(f"價格指數資料列欄位數不足：{r!r}")
                out[str(r[0]).strip()] = parse_number(r[1])
            return out
    return None


def _parse_stock_day_all(payload: Any) -> pd.DataFrame:
    """全市場收盤行情；空清單不正常，視為格式錯誤（先改用過期快取，且不寫入快取）。"""
    if not isinstance(payload, list):
        raise TwseFormatError(f"全市場收盤行情回應形狀不符：{type(payload).__name__}")
    if not payload:
        raise TwseFormatError("全市場收盤行情回應為空")
    rows = [
        {"date": roc_compact_to_date(str(r["Date"])), "code": str(r["Code"]).strip(), "close": parse_number(r.get("ClosingPrice"))}
        for r in payload
    ]
    frame = pd.DataFrame(rows, columns=["date", "code", "close"])
    frame["close"] = frame["close"].astype("Float64")
    return frame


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
